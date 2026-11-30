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


def enviar(nota, usuario, para=None, extra=''):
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
             + (f'\n{extra}\n' if extra else '')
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


def email_da_escola(nota):
    """E-mail da escola da nota (cadastro fiscal; senão, o do acesso da escola). '' se a nota não é de escola."""
    cliente = nota.participante.cliente or (nota.pedido.cliente if nota.pedido_id else None)
    if cliente is None:
        primeiro = nota.pedidos.select_related('cliente').first()
        cliente = primeiro.cliente if primeiro else None
    if cliente is None:
        return ''
    return nota.participante.email or getattr(cliente.user, 'email', '') or ''


def avisar_escola(nota_id):
    """Depois da autorização: manda XML e DANFE à escola, uma vez, se tudo permitir. Falha só fica registrada."""
    import logging
    from django.conf import settings as s
    from .models import PRODUCAO, Configuracao
    nota = Nota.objects.select_related('participante__cliente__user', 'pedido__cliente', 'criado_por').filter(pk=nota_id).first()
    if (nota is None or nota.status != Nota.AUTORIZADA or nota.ambiente != PRODUCAO or nota.importada
            or not Configuracao.atual().avisar_escola_por_email or not configurado() or nota.criado_por is None
            or nota.envios.filter(erro='').exists()):
        return None
    para = email_da_escola(nota)
    if not para:
        return None
    base = getattr(s, 'COOPEMA_URL', '').rstrip('/')
    try:
        return enviar(nota, nota.criado_por, para,
                      extra=f'O extrato e os documentos das entregas ficam em {base}/entregas/escola/documentos/'
                      if base else '')
    except ValidationError as erro:
        logging.getLogger(__name__).warning('Aviso da NF-e %s à escola não saiu: %s', nota.numero, erro.messages)
        return None
