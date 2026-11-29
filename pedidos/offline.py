"""Identidade e custódia por conta para a fila offline. Não altera domínio fiscal."""
import base64
from django.conf import settings
from django.core import signing
from django.http import JsonResponse
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_GET

COOKIE = 'coopema_offline_owner'
SALT = 'coopema-offline-owner-v2'

def identidade(user):
    owner = salted_hmac(SALT, str(user.pk), algorithm='sha256').hexdigest()
    key = salted_hmac('coopema-offline-key-v2', str(user.pk), algorithm='sha256').digest()
    return {'owner':owner, 'segredo':base64.urlsafe_b64encode(key).decode(),
            'prova':signing.dumps({'usuario':user.pk,'owner':owner},salt=SALT)}

@require_GET
def contexto(request):
    if not request.user.is_authenticated:
        resposta=JsonResponse({'erro':'offline_identidade'},status=401)
    else:
        resposta=JsonResponse(identidade(request.user))
    resposta['Cache-Control']='private, no-store'
    return resposta

class IsolamentoOffline:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        atual=identidade(request.user) if request.user.is_authenticated else None
        fila=request.path in ('/portal/caderno/campo/enviar/','/entregas/enviar/') or (
            request.path.startswith('/trator/') and request.path.endswith('/enviar/'))
        if request.method=='POST' and fila and atual:
            try:
                prova=signing.loads(request.headers.get('X-Coopema-Offline-Prova',''),salt=SALT,max_age=30*86400)
                valida=(prova=={'usuario':request.user.pk,'owner':atual['owner']}
                    and request.headers.get('X-Coopema-Offline-Owner')==atual['owner'])
            except signing.BadSignature:
                valida=False
            if not valida:
                resposta=JsonResponse({'ok':False,'erro':'offline_identidade',
                    'erros':['A conta mudou. Entre na conta que criou o registro para enviá-lo.']},status=403)
                resposta['Cache-Control']='no-store'
                return resposta
        resposta=self.get_response(request)
        # Login/logout podem alterar request.user durante o processamento.
        atual=identidade(request.user) if request.user.is_authenticated else None
        if atual:
            resposta['X-Coopema-Offline-Owner']=atual['owner']
            resposta['Cache-Control']='private, no-store'
            if request.COOKIES.get(COOKIE)!=atual['owner']:
                resposta.set_cookie(COOKIE,atual['owner'],secure=not settings.DEBUG,samesite='Strict')
        elif COOKIE in request.COOKIES:
            resposta.delete_cookie(COOKIE,samesite='Strict')
        return resposta
