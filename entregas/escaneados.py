"""
Guias de entrega assinadas, escaneadas em lote (PDF do scanner) ou fotografadas no celular.

1. O arquivo original fica guardado como veio (com SHA-256; o mesmo arquivo de novo não duplica).
2. Cada página vira um arquivo próprio (PDF de uma página, ou a foto) e, quando a página é uma imagem (como no
   PDF do scanner), uma imagem para leitura do QR.
3. O QR é lido no navegador da equipe (jsQR, o mesmo do entregador); o servidor confere a assinatura do código antes
   de anexar. Página sem QR legível é ligada ao pedido à mão. Nada é anexado sem a confirmação de uma pessoa.
"""
import hashlib
import io
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from pedidos.models import Pedido

from . import qr
from .models import LoteRecibos, PaginaRecibo

LIMITE = 60 * 1024 * 1024
LADO_MAXIMO = 2400  # px da imagem de leitura (QR de 2,6 cm fica com ~250 px)


def _jpeg(imagem):
    from PIL import Image
    imagem = imagem.convert('L') if imagem.mode not in ('L', 'RGB') else imagem
    escala = min(1, LADO_MAXIMO / max(imagem.size))
    if escala < 1:
        imagem = imagem.resize((round(imagem.width * escala), round(imagem.height * escala)), Image.LANCZOS)
    saida = io.BytesIO()
    imagem.save(saida, 'JPEG', quality=85)
    return saida.getvalue()


def _paginas_do_pdf(conteudo):
    """[(pdf de uma página, jpeg|None)]. A imagem é a maior da página (no PDF de scanner, a própria página)."""
    from pypdf import PdfReader, PdfWriter
    try:
        leitor = PdfReader(io.BytesIO(conteudo))
    except Exception:
        raise ValidationError('Não consegui abrir o PDF.')
    if leitor.is_encrypted:
        raise ValidationError('O PDF está protegido por senha.')
    saida = []
    for pagina in leitor.pages:
        escritor = PdfWriter()
        escritor.add_page(pagina)
        buffer = io.BytesIO()
        escritor.write(buffer)
        jpeg = None
        try:
            imagens = sorted(pagina.images, key=lambda i: len(i.data), reverse=True)
            if imagens:
                jpeg = _jpeg(imagens[0].image)
        except Exception:  # página sem imagem legível: fica para escolher à mão
            jpeg = None
        saida.append((buffer.getvalue(), jpeg))
    return saida


@transaction.atomic
def receber(nome, conteudo, usuario):
    """(lote, novo). PDF (várias páginas) ou foto (JPG/PNG)."""
    if len(conteudo) > LIMITE:
        raise ValidationError('O arquivo passa de 60 MB: divida o lote.')
    hash_ = hashlib.sha256(conteudo).hexdigest()
    existente = LoteRecibos.objects.filter(hash=hash_).first()
    if existente:
        return existente, False
    minusculo = nome.lower()
    if minusculo.endswith('.pdf'):
        paginas = _paginas_do_pdf(conteudo)
        extensao = 'pdf'
    elif minusculo.endswith(('.jpg', '.jpeg', '.png', '.webp')):
        from PIL import Image, ImageOps
        try:
            imagem = ImageOps.exif_transpose(Image.open(io.BytesIO(conteudo)))
        except Exception:
            raise ValidationError('Não consegui abrir a foto.')
        jpeg = _jpeg(imagem)
        paginas = [(jpeg, jpeg)]
        extensao = 'jpg'
    else:
        raise ValidationError('Envie o PDF do scanner ou a foto (JPG/PNG).')
    if not paginas:
        raise ValidationError('O arquivo não tem páginas.')
    lote = LoteRecibos(nome_original=nome[-200:], hash=hash_, paginas=len(paginas), enviado_por=usuario)
    lote.arquivo.save(nome[-80:], ContentFile(conteudo), save=False)
    lote.save()
    for n, (arquivo, jpeg) in enumerate(paginas, 1):
        p = PaginaRecibo(lote=lote, numero=n)
        p.arquivo.save(f'lote{lote.pk}-p{n}.{extensao}', ContentFile(arquivo), save=False)
        if jpeg:
            p.imagem.save(f'lote{lote.pk}-p{n}.jpg', ContentFile(jpeg), save=False)
        p.save()
    return lote, True


def pedidos_para_escolher():
    """Pedidos ativos recentes (para ligar à mão a página sem QR legível)."""
    desde = timezone.localdate() - timedelta(days=120)
    return (Pedido.objects.filter(status=Pedido.ATIVO, data_entrega__gte=desde)
            .select_related('cliente').order_by('-data_entrega', 'cliente__nome'))


@transaction.atomic
def anexar(pagina, usuario, *, codigo='', pedido=None):
    """Liga a página ao pedido: pelo QR lido (assinatura conferida aqui) ou pelo pedido escolhido."""
    pagina = PaginaRecibo.objects.select_for_update().get(pk=pagina.pk)
    if pagina.status == PaginaRecibo.ANEXADA:
        raise ValidationError(f'A página {pagina.numero} já está anexada.')
    if codigo:
        pk = qr.ler(codigo)
        if pk is None:
            raise ValidationError(f'Página {pagina.numero}: o QR lido não é um código válido da COOPEMA.')
        pedido = Pedido.objects.filter(pk=pk).first()
        if pedido is None:
            raise ValidationError(f'Página {pagina.numero}: pedido {pk} não existe.')
        pagina.codigo, pagina.como = qr.codigo(pedido), PaginaRecibo.QR
    elif pedido is not None:
        pagina.como = PaginaRecibo.MANUAL
    else:
        raise ValidationError('Leia o QR ou escolha o pedido.')
    pagina.pedido, pagina.status = pedido, PaginaRecibo.ANEXADA
    pagina.decidido_por, pagina.decidido_em = usuario, timezone.now()
    pagina._history_user = usuario
    pagina.save()
    return pagina


@transaction.atomic
def descartar(pagina, usuario, motivo):
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise ValidationError('Diga por que a página é descartada (ex.: "página em branco").')
    pagina = PaginaRecibo.objects.select_for_update().get(pk=pagina.pk)
    if pagina.status == PaginaRecibo.ANEXADA:
        raise ValidationError('Página anexada: desfaça antes.')
    pagina.status, pagina.observacao = PaginaRecibo.DESCARTADA, motivo[:200]
    pagina.decidido_por, pagina.decidido_em = usuario, timezone.now()
    pagina._history_user = usuario
    pagina.save()
    return pagina


@transaction.atomic
def desfazer(pagina, usuario):
    pagina = PaginaRecibo.objects.select_for_update().get(pk=pagina.pk)
    pagina.status, pagina.pedido, pagina.codigo, pagina.como = PaginaRecibo.PENDENTE, None, '', ''
    pagina.decidido_por, pagina.decidido_em = usuario, timezone.now()
    pagina._history_user = usuario
    pagina.save()
    return pagina
