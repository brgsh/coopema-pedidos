"""Standalone staging runner. Never reads production data or credentials."""
import json
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parents[2]
CODE = Path(__file__).resolve().parents[1]
RUNTIME = BASE / 'runtime'
PORT = 20401
os.umask(0o077)
sys.dont_write_bytecode = True
for k in list(os.environ):
    if k.startswith(('DJANGO_', 'FISCAL_', 'COOPEMA_', 'RECIBOS_', 'SEFAZ_', 'AWS_')):
        del os.environ[k]
os.environ.update(DJANGO_SETTINGS_MODULE='config.settings', DJANGO_DEBUG='1',
                  DJANGO_SECRET_KEY='FICTICIO-EXCLUSIVO-PREPRODUCAO-20261110',
                  DJANGO_DB_PATH=str(RUNTIME / 'temp/staging.sqlite3'),
                  DJANGO_MEDIA_ROOT=str(RUNTIME / 'midia'), TMPDIR=str(RUNTIME / 'temp'),
                  DJANGO_ALLOWED_HOSTS='127.0.0.1,localhost,testserver', COOPEMA_CONSULTAS_OFICIAIS='0')
for p in (RUNTIME/'temp', RUNTIME/'midia', RUNTIME/'evidencias'):
    p.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(CODE))
os.chdir(CODE)


def guard(event, args):
    if event in ('socket.connect', 'socket.connect_ex', 'socket.bind'):
        address = args[1]
        if not isinstance(address, tuple) or address[0] not in ('127.0.0.1', '::1'):
            raise PermissionError('STAGING: rede externa bloqueada')
        if event == 'socket.bind' and address[1] != PORT:
            raise PermissionError('STAGING: porta inesperada')
    if event == 'socket.getaddrinfo' and args[0] not in ('127.0.0.1', 'localhost', '::1'):
        raise PermissionError('STAGING: DNS externo bloqueado')
    if event in ('subprocess.Popen', 'os.system'):
        raise PermissionError('STAGING: subprocessos externos bloqueados')
    if event == 'sqlite3.connect':
        from urllib.parse import unquote, urlsplit
        name = str(args[0])
        if name == ':memory:' or name.startswith('file:memory'):
            return
        path = unquote(urlsplit(name).path) if name.startswith('file:') else name
        if not Path(path).resolve().is_relative_to(RUNTIME/'temp'):
            raise PermissionError('STAGING: banco externo bloqueado')
    if event == 'open':
        path, mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)):
            p = Path(os.fsdecode(path)).resolve()
            if p.is_relative_to(CODE/'dados'):
                raise PermissionError('STAGING: corpus herdado bloqueado; apenas fixtures fictícias')
            if p.is_relative_to('/var/lib/coopema-pedidos') or p.is_relative_to('/etc/coopema-pedidos'):
                raise PermissionError('STAGING: dados e configuração ativos bloqueados')
            writing = (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (
                isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
            if writing and not p.is_relative_to(RUNTIME):
                raise PermissionError('STAGING: escrita fora do runtime bloqueada')
    if event in ('os.remove', 'os.rmdir', 'os.mkdir', 'os.rename', 'os.chmod'):
        for path in args[:2] if event == 'os.rename' else args[:1]:
            if isinstance(path, (str, bytes, os.PathLike)) and not Path(os.fsdecode(path)).resolve().is_relative_to(RUNTIME):
                raise PermissionError('STAGING: alteração externa bloqueada')


sys.addaudithook(guard)
import django
django.setup()
from django.conf import settings
settings.STORAGES['staticfiles']['BACKEND'] = 'django.contrib.staticfiles.storage.StaticFilesStorage'
settings.STATIC_ROOT = RUNTIME/'temp/static'
settings.PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
settings.SESSION_COOKIE_NAME = 'coopema_preproducao_session'
settings.DATABASES['default'].setdefault('TEST', {})['NAME'] = str(RUNTIME/'temp/teste.sqlite3')
class PausaFicticia:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        if 'testar' not in sys.argv and request.method == 'POST' and '/enviar/' in request.path and (RUNTIME/'pausar-envios').exists() and request.headers.get('X-Coopema-Ensaio')!='F07-ENVIO-CONTROLADO':
            from django.http import HttpResponse
            return HttpResponse('Envios suspensos somente no ensaio fictício.', status=503)
        return self.get_response(request)
settings.MIDDLEWARE.append('__main__.PausaFicticia' if __name__ == '__main__' else 'migracao_nextjs.ambiente.PausaFicticia')
if (RUNTIME/'confianca-ficticia.json').exists():
    settings.RECIBOS_CERTIFICADOS_CONFIAVEIS = json.loads((RUNTIME/'confianca-ficticia.json').read_text())
assert not (CODE/'.env').exists()
assert settings.BASE_DIR == CODE
from django.core.management import call_command

if __name__ == '__main__':
    modo = sys.argv[1] if len(sys.argv) > 1 else 'servir'
    if modo == 'migrar':
        call_command('migrate', interactive=False, verbosity=1)
    elif modo == 'testar':
        settings.MEDIA_ROOT=RUNTIME/'midia-testes'
        settings.MEDIA_ROOT.mkdir(exist_ok=True)
        # TransactionTestCase flushes data-migration seeds at teardown. Restore
        # a pristine migrated template for each retained-file test run.
        import sqlite3
        from django.test.runner import DiscoverRunner
        from django.db import connection
        template=RUNTIME/'temp/teste-inicial.sqlite3'
        class RunnerIsolado(DiscoverRunner):
            def build_suite(self,*args,**kwargs):
                suite=super().build_suite(*args,**kwargs)
                from django.test.runner import iter_test_cases
                from unittest import skip
                for teste in iter_test_cases(suite):
                    if teste.id()=='pedidos.tests.ImportacaoTests.test_importa_uma_vez_so':
                        metodo=teste._testMethodName
                        setattr(teste,metodo,skip('Corpus original bloqueado neste staging; importação sintética coberta separadamente.')(getattr(teste,metodo)))
                return suite
            def setup_databases(self,**kwargs):
                result=super().setup_databases(**kwargs)
                if not template.exists():
                    with sqlite3.connect(template) as dest:
                        connection.ensure_connection();connection.connection.backup(dest)
                return result
        settings.TEST_RUNNER='__main__.RunnerIsolado'
        if '--keepdb' in sys.argv and template.exists():
            with sqlite3.connect(template) as src,sqlite3.connect(RUNTIME/'temp/teste.sqlite3') as dest:src.backup(dest)
        os.environ['COOPEMA_TESTE_CONCORRENCIA'] = '1'
        call_command('test', *sys.argv[2:], interactive=False, verbosity=2)
    elif modo == 'preparar':
        from migracao_nextjs.fixture import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote08':
        from migracao_nextjs.fixture_lote08 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote02':
        from migracao_nextjs.fixture_lote02 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote03':
        from migracao_nextjs.fixture_lote03 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote04':
        from migracao_nextjs.fixture_lote04 import preparar
        preparar(RUNTIME)
    elif modo == 'regressao-final-lote07':
        from migracao_nextjs.fixture_lote07 import regressao_final
        regressao_final(RUNTIME)
    elif modo == 'complementar-lote07':
        from migracao_nextjs.fixture_lote07 import complementar
        complementar(RUNTIME)
    elif modo == 'preparar-lote07':
        from migracao_nextjs.fixture_lote07 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote06':
        from migracao_nextjs.fixture_lote06 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-lote05':
        from migracao_nextjs.fixture_lote05 import preparar
        preparar(RUNTIME)
    elif modo == 'preparar-sobras-lote05':
        from migracao_nextjs.fixture_lote05 import preparar_sobras
        preparar_sobras(RUNTIME)
    elif modo == 'servir':
        from migracao_nextjs.fixture_lote03 import instalar_calendario
        instalar_calendario()
        from migracao_nextjs.transporte_simulado import instalar
        instalar(RUNTIME)
        from migracao_nextjs.transporte_fiscal_lote05 import instalar as instalar_fiscal
        instalar_fiscal(RUNTIME)
        from django.core.wsgi import get_wsgi_application
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from socketserver import ThreadingMixIn
        from wsgiref.simple_server import make_server, WSGIServer
        class Server(ThreadingMixIn, WSGIServer):
            daemon_threads = True
        with make_server('127.0.0.1', PORT, StaticFilesHandler(get_wsgi_application()), server_class=Server) as server:
            print(f'Django fictício pronto: 127.0.0.1:{PORT}', flush=True)
            server.serve_forever()
    else:
        raise SystemExit('Use migrar, preparar, testar ou servir.')
