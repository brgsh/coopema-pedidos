"""
QR único da guia de entrega do Estado: "E<nº do pedido>-<10 letras de assinatura>". A assinatura vem da chave secreta
do servidor; ninguém inventa o código de outro pedido. O QR leva o endereço /entregas/r/<código>/ (aberto por
qualquer câmera); o código sozinho não mostra nada: quem abre precisa estar logado e ter acesso àquele pedido.
"""
import re

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac

SALT = 'coopema-entrega-estado-v1'
PADRAO = re.compile(r'E(\d{1,9})-([0-9A-F]{10})')


def _assinatura(pk):
    return salted_hmac(SALT, str(pk), algorithm='sha256').hexdigest()[:10].upper()


def codigo(pedido):
    return f'E{pedido.pk}-{_assinatura(pedido.pk)}'


def endereco(pedido):
    base = getattr(settings, 'COOPEMA_URL', 'https://pedidos.bastosborges.adv.br').rstrip('/')
    return f'{base}/entregas/r/{codigo(pedido)}/'


def ler(texto):
    """Número do pedido de um código (ou do endereço lido pela câmera), ou None se não for um código válido."""
    m = PADRAO.search(str(texto or '').upper())
    if not m:
        return None
    pk, assinatura = int(m.group(1)), m.group(2)
    return pk if constant_time_compare(assinatura, _assinatura(pk)) else None


def desenho(pedido, tamanho):
    """QR como desenho do ReportLab (para a guia em PDF)."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    widget = QrCodeWidget(endereco(pedido), barLevel='M')
    x1, y1, x2, y2 = widget.getBounds()
    largura, altura = x2 - x1, y2 - y1
    d = Drawing(tamanho, tamanho, transform=[tamanho / largura, 0, 0, tamanho / altura, 0, 0])
    d.add(widget)
    return d
