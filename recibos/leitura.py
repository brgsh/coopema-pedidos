"""
Texto dos documentos que a SMED manda (.doc do Word 97-2003, .docx, .pdf, .odt, .txt e e-mail salvo). Só lê:
quem decide o que fazer com o texto é a pessoa (ou o assistente, como proposta para a pessoa conferir).
Imagem não tem texto (sem OCR): devolve vazio.
"""
import io
import re
import struct
import zipfile
from email import policy
from email.parser import BytesParser


class SemTexto(Exception):
    pass


def _doc(conteudo):
    """Word 97-2003: texto pela tabela de peças (CLX) do fluxo WordDocument."""
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(conteudo))
    wd = ole.openstream('WordDocument').read()
    flags = struct.unpack_from('<H', wd, 0x0A)[0]
    tabela = ole.openstream('1Table' if flags & 0x0200 else '0Table').read()
    fc_clx, lcb_clx = struct.unpack_from('<II', wd, 0x01A2)
    clx = tabela[fc_clx:fc_clx + lcb_clx]
    i = 0
    while i < len(clx) and clx[i] == 1:  # Prc (formatação), pula
        i += 3 + struct.unpack_from('<H', clx, i + 1)[0]
    if i >= len(clx) or clx[i] != 2:
        raise SemTexto('Documento do Word sem tabela de texto.')
    lcb = struct.unpack_from('<I', clx, i + 1)[0]
    plc = clx[i + 5:i + 5 + lcb]
    n = (lcb - 4) // 12
    cps = struct.unpack_from(f'<{n + 1}I', plc, 0)
    partes = []
    for k in range(n):
        fc = struct.unpack_from('<I', plc, 4 * (n + 1) + 8 * k + 2)[0]
        tam = cps[k + 1] - cps[k]
        if fc & 0x40000000:
            ini = (fc & 0x3FFFFFFF) // 2
            partes.append(wd[ini:ini + tam].decode('cp1252', 'replace'))
        else:
            partes.append(wd[fc:fc + 2 * tam].decode('utf-16-le', 'replace'))
    texto = ''.join(partes)
    for de, para in (('\r', '\n'), ('\x07', ' | '), ('\x0b', '\n'), ('\x0c', '\n')):
        texto = texto.replace(de, para)
    return texto


def _xml_zip(conteudo, membro):
    xml = zipfile.ZipFile(io.BytesIO(conteudo)).read(membro).decode('utf-8', 'replace')
    xml = re.sub(r'</(w:p|text:p|text:h)>', '\n', xml)
    xml = re.sub(r'<(w:tab|text:tab)[^>]*/>', ' ', xml)
    texto = re.sub(r'<[^>]+>', '', xml)
    return (texto.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
            .replace('&apos;', "'"))


def _pdf(conteudo):
    import pypdf
    return '\n'.join(p.extract_text() or '' for p in pypdf.PdfReader(io.BytesIO(conteudo)).pages)


def _eml(conteudo):
    msg = BytesParser(policy=policy.default).parsebytes(conteudo)
    corpo = msg.get_body(preferencelist=('plain', 'html'))
    texto = corpo.get_content() if corpo else ''
    if corpo is not None and corpo.get_content_type() == 'text/html':
        texto = re.sub(r'<[^>]+>', ' ', texto)
    cabecalho = f"De: {msg.get('from', '')}\nData: {msg.get('date', '')}\nAssunto: {msg.get('subject', '')}\n\n"
    return cabecalho + texto


def _txt(conteudo):
    for cod in ('utf-8', 'cp1252'):
        try:
            return conteudo.decode(cod)
        except UnicodeDecodeError:
            continue
    return conteudo.decode('latin-1')


def texto(nome, conteudo):
    """Texto limpo do documento, linha a linha. Levanta SemTexto quando não há o que ler."""
    n = nome.lower()
    try:
        if n.endswith('.doc'):
            t = _doc(conteudo)
        elif n.endswith('.docx'):
            t = _xml_zip(conteudo, 'word/document.xml')
        elif n.endswith('.odt'):
            t = _xml_zip(conteudo, 'content.xml')
        elif n.endswith('.pdf'):
            t = _pdf(conteudo)
        elif n.endswith('.eml'):
            t = _eml(conteudo)
        elif n.endswith('.txt'):
            t = _txt(conteudo)
        else:
            raise SemTexto('Este tipo de arquivo não tem texto para ler (imagem ou formato fechado).')
    except SemTexto:
        raise
    except Exception as e:
        raise SemTexto(f'Não foi possível ler o documento ({e.__class__.__name__}).') from e
    linhas = [' '.join(''.join(c for c in l if c >= ' ').split()) for l in t.split('\n')]
    t = '\n'.join(l for l in linhas if l)
    if len(t) < 10:
        raise SemTexto('O documento não tem texto (talvez seja uma imagem digitalizada).')
    return t
