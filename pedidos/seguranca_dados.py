"""Small shared redaction policy for consultation DTOs, never a credential transport."""
import re
from django.db import models
SENSIVEIS=re.compile(r'password|senha|token|secret|segredo|private.?key|chave.?privada|authorization|cookie|session|csrf',re.I)
def sensivel(nome):return bool(SENSIVEIS.search(str(nome)))
def texto(valor):
 s=str(valor) if valor is not None else ''
 s=re.sub(r'-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z ]+ )?PRIVATE KEY-----|$)','[chave privada ocultada]',s)
 return re.sub(r'(?i)\b(password|senha|token|secret|segredo|authorization|api_key)[\"\']?\s*[:=]\s*(?:"[^"\n]*"|\'[^\'\n]*\'|[^\s;,]+)',r'\1=[oculto]',s)
def valor(v):
 if isinstance(v,str):return texto(v)
 if isinstance(v,dict):return {str(k):valor(x) for k,x in v.items() if not sensivel(k)}
 if isinstance(v,(list,tuple)):return [valor(x) for x in v]
 return v

def campo_publico(f):return not sensivel(f.name) and not isinstance(f,(models.FileField,models.BinaryField,models.JSONField)) and not f.name.startswith('xml')


def contem_credencial(v):
 if isinstance(v,dict):return any(sensivel(k) or contem_credencial(x) for k,x in v.items())
 if isinstance(v,(tuple,list)):return any(contem_credencial(x) for x in v)
 return isinstance(v,str) and texto(v)!=v
