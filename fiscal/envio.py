"""
Envio do XML autorizado e do DANFE por e-mail ao destinatário (o e-mail do cadastro dele, "recebe o XML").

Só por ação da pessoa, nota a nota. Cada envio fica registrado (para quem, quando, por quem, e o erro se falhou).
Sem servidor de e-mail configurado (EMAIL_HOST em /etc/coopema-pedidos/env), o botão explica o que falta e nada sai.
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email

from . import leitura, sefaz
from .models import EnvioNota, Nota


def configurado():
    """SMTP com servidor definido no env (ou outro backend, como o de testes)."""
    if settings.EMAIL_BACKEND.endswith('smtp.EmailBackend'):
        return bool(settings.EMAIL_HOST)
    return True


def destinatarios(texto):
    lista = [e for e in re.split(r'[;,\s]+', texto or '') if e]
    for e in lista:
        try:
            validate_email(e)
        except ValidationError:
            raise ValidationError(f'E-mail inválido: {e}')
    if not lista:
        raise ValidationError('Informe o e-mail do destinatário (ou cadastre no destinatário da nota).')
    if len(lista) > 5:
        raise ValidationError('No máximo 5 e-mails por envio.')
    return lista


def enviar(nota, usuario, para=None):
    if nota.status not in (Nota.AUTORIZADA, Nota.CANCELADA) or not nota.xml_autorizado:
        raise ValidationError('Só se envia nota autorizada (ou cancelada, com o XML do cancelamento).')
    if not configurado():
        raise ValidationError('Envio de e-mail não configurado no servidor: defina EMAIL_HOST, EMAIL_HOST_USER, '
                              'EMAIL_HOST_PASSWORD e DEFAULT_FROM_EMAIL em /etc/coopema-pedidos/env.')
    lista = destinatarios(para or nota.participante.email)
    cancelada = nota.status == Nota.CANCELADA
    assunto = f'NF-e {nota.numero} {"CANCELADA " if cancelada else ""}— COOPEMA'
    corpo = (f'Prezados,\n\nSeguem em anexo o XML e o DANFE da NF-e nº {nota.numero}, série '
             f'{nota.serie}, emitida pela COOPEMA para {nota.participante.nome}.\n'
             f'Chave de acesso: {nota.chave}\n'
             + ('\nATENÇÃO: esta nota foi CANCELADA; o XML do cancelamento também está anexo.\n' if cancelada else '')
             + '\nConsulta: https://www.nfe.fazenda.gov.br/portal/consultaRecaptcha.aspx\n\n'
             'Mensagem enviada pelo sistema da COOPEMA.')
    msg = EmailMessage(assunto, corpo, settings.DEFAULT_FROM_EMAIL, lista,
                       reply_to=[getattr(settings, 'EMAIL_RESPOSTA', '') or settings.DEFAULT_FROM_EMAIL])
    msg.attach(leitura.nome_do_arquivo(nota, 'xml'), nota.xml_autorizado.encode('utf-8'), 'application/xml')
    msg.attach(leitura.nome_do_arquivo(nota, 'pdf'), sefaz.danfe(nota), 'application/pdf')
    if cancelada and nota.xml_cancelamento:
        msg.attach(leitura.nome_do_arquivo(nota, 'cancelamento.xml'), nota.xml_cancelamento.encode('utf-8'),
                   'application/xml')
    registro = EnvioNota(nota=nota, para='; '.join(lista)[:300], enviado_por=usuario)
    try:
        msg.send(fail_silently=False)
    except Exception as erro:  # SMTP fora, senha errada...: registra e avisa
        registro.erro = f'{type(erro).__name__}: {erro}'[:300]
        registro.save()
        raise ValidationError(f'O e-mail não saiu: {registro.erro}')
    registro.save()
    return registro
